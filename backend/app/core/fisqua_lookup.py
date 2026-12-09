"""
This module deals with the two questions the unit asks Fisqua on an admin's
or an operator's behalf: whether Fisqua's workspace holds a reference code
(check_reference_code, contract 1.8), asked before an admin's code is saved
in fisqua mode, and the description search (search_descriptions, contract
1.10). Both go through the gated transport (get_lookup_transport), the
link's call budget, its configuration stop, the offsite hold and the
redaction of app.core.fisqua_outbox, and answer with CodeRefused or
SearchRefused when they cannot.

The unit's mode and the messages its refusals share are app.core.unit_mode's.

Its tests are in backend/tests/unit (test_unit_mode.py,
test_description_search.py, test_volume_code_race.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core import fisqua_contract as fc
from app.core import offsite_hold
from app.core.unit_mode import (
    FISQUA,
    FISQUA_NO_LOOKUP,
    FISQUA_NO_LOOKUP_MESSAGE,
    FISQUA_NOT_CONFIGURED,
    FISQUA_UNREACHABLE,
    FISQUA_UNREACHABLE_MESSAGE,
    OFF_STATUS,
    QUERY_TOO_SHORT,
    RATE_LIMITED,
    SEARCH_MESSAGES,
    UNKNOWN_REFERENCE_CODE,
    UNKNOWN_REFERENCE_CODE_MESSAGE,
    mode,
)


# ---------------------------------------------------------------------------
# The reference code lookup (contract 1.8)
# ---------------------------------------------------------------------------

class CodeRefused(Exception):
    """A reference code an admin gave in fisqua mode that cannot be saved: an HTTP status and a detail."""

    def __init__(self, status: int, code: str, message: str, reference_code: str, error: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.reference_code = reference_code
        self.error = error

    def detail(self) -> dict:
        detail = {"code": self.code, "message": self.message, "referenceCode": self.reference_code}
        if self.error is not None:
            detail["error"] = self.error
        return detail


def get_lookup_transport():
    """The gated transport the reference-code lookup uses (no bypass); a seam for the tests."""
    from app.core import fisqua_outbox

    return fisqua_outbox.get_transport()


def check_reference_code(db: Session, reference_code: str, *, transport=None,
                         now: Optional[datetime] = None) -> Any:
    """Ask Fisqua whether its workspace holds `reference_code`; return the description, or raise CodeRefused.

    One GET /api/capture/v1/descriptions/{code} through the link's call
    budget, configuration stop, hold and redaction. 200: the description.
    404 with rule unknown-reference-code: 422 unknown_reference_code. A
    200 whose referenceCode is not exactly `reference_code`: 422
    unknown_reference_code; a 200 without a string referenceCode: 409
    fisqua_unreachable. A
    bare 404 or a 405: 409 fisqua_no_lookup (a Fisqua without 1.8). A
    401, 403 or redirect is recorded as the link's configuration stop, as
    on every other path, and with a network error, a timeout, a 429 or
    any other answer is 409 fisqua_unreachable; a Retry-After holds the
    link back as elsewhere.
    """
    from app.core import fisqua_outbox
    from app.core.fisqua_outbox import NullTransport, TransportResult

    if not fisqua_outbox.fisqua_configured():
        raise _lookup_unreachable(reference_code, "not_configured")
    if offsite_hold.held("Fisqua reference code lookup"):
        raise _lookup_unreachable(reference_code, "held")
    if fisqua_outbox.config_error() is not None:
        raise _lookup_unreachable(reference_code, "config_error: the link is stopped until its configuration changes")
    # The gated transport: the lookup runs only in fisqua mode, so it needs no
    # bypass, and a switch out of fisqua made meanwhile stops it (off_in_this_mode).
    owned = transport is None
    transport = transport if transport is not None else get_lookup_transport()
    try:
        if isinstance(transport, NullTransport):
            raise _lookup_unreachable(reference_code, "not_configured")
        if fisqua_outbox.call_budget.cooling():
            raise _lookup_unreachable(reference_code, "cooling_down")
        if not fisqua_outbox.call_budget.take():
            raise _lookup_unreachable(reference_code, "rate_limited")
        try:
            answer = transport.get_description(reference_code)
        except Exception as exc:
            answer = TransportResult(outcome="error", error=f"{type(exc).__name__}: {exc}")
        return _lookup_answer(fisqua_outbox._redacted(answer), reference_code, now)
    finally:
        if owned:
            fisqua_outbox.close_transport(transport)


def _lookup_unreachable(reference_code: str, error: str) -> CodeRefused:
    """check_reference_code's 409 fisqua_unreachable, with `error`."""
    return CodeRefused(409, FISQUA_UNREACHABLE, FISQUA_UNREACHABLE_MESSAGE.format(code=reference_code),
                       reference_code, error)


def _lookup_answer(answer, reference_code: str, now: Optional[datetime]) -> Any:
    """What check_reference_code makes of Fisqua's (redacted) answer: the description, or CodeRefused."""
    from app.core import fisqua_outbox

    if answer.outcome == "description":
        return _described(answer.response, reference_code)
    if answer.outcome == "unknown_code":
        raise CodeRefused(422, UNKNOWN_REFERENCE_CODE, UNKNOWN_REFERENCE_CODE_MESSAGE.format(code=reference_code),
                          reference_code)
    if answer.outcome == "unsupported":
        raise CodeRefused(409, FISQUA_NO_LOOKUP, FISQUA_NO_LOOKUP_MESSAGE, reference_code,
                          f"unsupported: HTTP {answer.status_code}")
    _hold_link_back(answer, now)
    raise _lookup_unreachable(reference_code,
                              f"{answer.outcome}: {fisqua_outbox.scrub(answer.error or answer.outcome)}")


def _described(body: Any, reference_code: str) -> Any:
    """A 200's description when its referenceCode is exactly `reference_code`; CodeRefused otherwise."""
    answered = body.get(fc.F_REFERENCE_CODE) if isinstance(body, dict) else None
    if not isinstance(answered, str):
        raise _lookup_unreachable(reference_code, f"unreadable: the answer has no {fc.F_REFERENCE_CODE}")
    if answered != reference_code:
        # Not the description asked for: the code is not known as given.
        raise CodeRefused(422, UNKNOWN_REFERENCE_CODE,
                          UNKNOWN_REFERENCE_CODE_MESSAGE.format(code=reference_code), reference_code)
    return body


def _hold_link_back(answer, now: Optional[datetime]) -> None:
    """A 401, 403 or redirect is recorded as the link's configuration stop; a Retry-After cools the call budget down."""
    from app.core import fisqua_outbox

    if answer.outcome == "config_error":
        fisqua_outbox.record_config_error(answer.status_code, answer.reason,
                                          fisqua_outbox._naive(now) or fisqua_outbox._now())
    elif answer.retry_after is not None:
        fisqua_outbox.call_budget.cool_down(answer.retry_after)


def check_reference_codes(db: Session, codes) -> None:
    """check_reference_code for each distinct non-empty code, in order."""
    seen = set()
    for code in codes:
        if code is None or code in seen:
            continue
        seen.add(code)
        check_reference_code(db, code)


# ---------------------------------------------------------------------------
# The description search (contract 1.10)
# ---------------------------------------------------------------------------

class SearchRefused(Exception):
    """A description search that gets no list: an HTTP status, a problem code, and a Retry-After when there is one."""

    def __init__(self, status: int, code: str, error: Optional[str] = None,
                 retry_after: Optional[int] = None):
        super().__init__(SEARCH_MESSAGES[code])
        self.status = status
        self.code = code
        self.message = SEARCH_MESSAGES[code]
        self.error = error
        self.retry_after = retry_after

    def detail(self) -> dict:
        detail = {"code": self.code, "message": self.message}
        if self.error is not None:
            detail["error"] = self.error
        return detail


def _seconds(value: float) -> int:
    """A Retry-After in whole seconds, rounded up, at least 1."""
    import math

    return max(1, math.ceil(value))


def _text_or_none(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _search_entry(entry: Any) -> Optional[dict]:
    """One result in the 1.8 answer's shape, or None for an entry without a string referenceCode."""
    if not isinstance(entry, dict) or not isinstance(entry.get(fc.F_REFERENCE_CODE), str):
        return None
    dates = entry.get(fc.F_DATES)
    dates = dates if isinstance(dates, dict) else {}
    title = entry.get(fc.F_TITLE)
    return {
        fc.F_REFERENCE_CODE: entry[fc.F_REFERENCE_CODE],
        fc.F_TITLE: title if isinstance(title, str) else "",
        fc.F_LEVEL: _text_or_none(entry.get(fc.F_LEVEL)),
        fc.F_DATES: {key: _text_or_none(dates.get(key))
                     for key in (fc.F_DATES_DISPLAY, fc.F_DATES_START, fc.F_DATES_END)},
    }


def search_descriptions(db: Session, q: Optional[str], *, transport=None,
                        now: Optional[datetime] = None) -> dict:
    """Search Fisqua's descriptions for `q` (contract 1.10); the answer for the form, or raise SearchRefused.

    Only in fisqua mode (409 off_in_this_mode) with Fisqua configured (409
    fisqua_not_configured). `q` is trimmed; under fc.SEARCH_MIN_CHARS
    characters it is a 400 query_too_short, and Fisqua is not called.
    Otherwise one GET /api/capture/v1/descriptions?q= through what the 1.8
    lookup goes through: the hold, the configuration stop, the gated
    transport and the link's call budget, taken with
    fc.SEARCH_RESERVED_CALLS held back for the decisions reads and the
    save-time 1.8 lookup. The session's transaction is committed after the
    mode is read, so no pooled connection is held while Fisqua answers; the
    rest needs no database. The call has its own short timeout
    (fc.SEARCH_TIMEOUT_SECONDS).

    200 from Fisqua: {results}, each entry in the 1.8 shape, entries
    without a string referenceCode dropped, at most fc.SEARCH_MAX_RESULTS;
    a 200 without a results list is 503 fisqua_unreachable. A bare 404 or a
    405 (a Fisqua without 1.10): {results: [], search: False}. 400
    query-too-short: 400 query_too_short. 429, or the budget spent or
    cooling down: 429 rate_limited, with the Retry-After when there is
    one (none when the reserve stops it), and Fisqua's Retry-After holds the link back as elsewhere. 401,
    403 or a redirect is recorded as the link's configuration stop, as the
    lookup records it, and is 503 fisqua_unreachable, as are a stop
    already in place, the hold, 5xx, any other answer, a timeout and a
    network failure. A switch out of fisqua mode meanwhile: 409
    off_in_this_mode.
    """
    from app.core import fisqua_outbox
    from app.core.fisqua_outbox import TransportResult

    if mode(db) != FISQUA:
        raise SearchRefused(409, OFF_STATUS)
    if not fisqua_outbox.fisqua_configured():
        raise SearchRefused(409, FISQUA_NOT_CONFIGURED)
    query = (q or "").strip()
    if len(query) < fc.SEARCH_MIN_CHARS:
        raise SearchRefused(400, QUERY_TOO_SHORT)
    # Nothing below reads the database: release its connection to the pool
    # before a call that can take up to the search's timeout.
    db.commit()
    if offsite_hold.held("Fisqua description search"):
        raise SearchRefused(503, FISQUA_UNREACHABLE, "held")
    if fisqua_outbox.config_error() is not None:
        raise SearchRefused(503, FISQUA_UNREACHABLE,
                            "config_error: the link is stopped until its configuration changes")
    owned = transport is None
    transport = transport if transport is not None else get_lookup_transport()
    try:
        _take_search_call(transport)
        try:
            answer = transport.search_descriptions(query)
        except Exception as exc:
            answer = TransportResult(outcome="error", error=f"{type(exc).__name__}: {exc}")
        return _search_answer(fisqua_outbox._redacted(answer), now)
    finally:
        if owned:
            fisqua_outbox.close_transport(transport)


def _take_search_call(transport) -> None:
    """SearchRefused unless the transport is configured and the call budget, less its reserve, gives a call."""
    from app.core import fisqua_outbox
    from app.core.fisqua_outbox import NullTransport

    if isinstance(transport, NullTransport):
        raise SearchRefused(409, FISQUA_NOT_CONFIGURED)
    if fisqua_outbox.call_budget.cooling():
        raise SearchRefused(429, RATE_LIMITED, "cooling_down",
                            _seconds(fisqua_outbox.call_budget.cooling_for()))
    if not fisqua_outbox.call_budget.take(reserve=fc.SEARCH_RESERVED_CALLS):
        raise SearchRefused(429, RATE_LIMITED, "rate_limited")


def _search_answer(answer, now: Optional[datetime]) -> dict:
    """What search_descriptions makes of Fisqua's (redacted) answer: the answer for the form, or SearchRefused."""
    from app.core import fisqua_outbox

    if answer.outcome == "search":
        return _search_results(answer.response)
    if answer.outcome == "unsupported":
        return {fc.F_RESULTS: [], "search": False}
    if answer.outcome == "query_too_short":
        raise SearchRefused(400, QUERY_TOO_SHORT)
    if answer.outcome == OFF_STATUS:
        raise SearchRefused(409, OFF_STATUS)
    _hold_link_back(answer, now)
    error = f"{answer.outcome}: {fisqua_outbox.scrub(answer.error or answer.outcome)}"
    if answer.status_code == 429:
        raise SearchRefused(429, RATE_LIMITED, error,
                            _seconds(answer.retry_after) if answer.retry_after is not None else None)
    raise SearchRefused(503, FISQUA_UNREACHABLE, error)


def _search_results(response: Any) -> dict:
    """A 200's {results}: entries in the 1.8 shape, those without a string referenceCode dropped, at most
    fc.SEARCH_MAX_RESULTS."""
    results = response.get(fc.F_RESULTS) if isinstance(response, dict) else None
    if not isinstance(results, list):
        raise SearchRefused(503, FISQUA_UNREACHABLE, f"unreadable: the answer has no {fc.F_RESULTS} list")
    entries = [e for e in (_search_entry(entry) for entry in results) if e is not None]
    return {fc.F_RESULTS: entries[:fc.SEARCH_MAX_RESULTS]}
