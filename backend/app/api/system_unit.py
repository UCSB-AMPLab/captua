"""The /system routes for the unit's mode, its capture key and its time zone.

GET and PUT /unit (the unit's mode, projects setting, language and colour
card shots, app.core.unit_mode), PUT /unit/capture-key, and GET and PUT
/timezone (app.core.timezone, set through the system helper).

The handlers are registered on the router in app.api.system, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_system_timezone.py tests/unit/test_unit_mode_set_by.py
tests/unit/test_colour_card_setting.py

Version: 0.5.0
"""

import threading
from typing import Literal, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.user import User
from app.api.system_access import allow_admin, allow_contributor, allow_read_only


# ---------------------------------------------------------------------------
# The unit's mode and projects setting (app.core.unit_mode)
# ---------------------------------------------------------------------------

class UnitUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Optional[Literal["offline", "backup", "fisqua"]] = None
    projectsEnabled: Optional[bool] = None
    # Leaving offline mode while volumes are kept on the unit (NEH-320).
    keptVolumes: Optional[Literal["include", "keep"]] = None
    # The unit's language (NEH-336); null or absent leaves it.
    defaultLanguage: Optional[Literal["es", "en"]] = None
    # Whether operators are asked for colour card shots (NEH-340); null or absent leaves it.
    colourCardShots: Optional[StrictBool] = None


# The keys a capture chord may never be (the frontend's capture-key.ts):
# a modifier on its own, a dead key, and a key the browser cannot name.
UNBINDABLE_KEYS = frozenset({"Control", "Alt", "Shift", "Meta", "Dead", "Unidentified"})


CHORD_KEY_MAX = 32


class CaptureChord(BaseModel):
    """One chord as the frontend stores it (CaptureChord in capture-key.ts): KeyboardEvent.key and four modifiers.

    Strict: the modifiers are JSON booleans and the key a string of 1 to
    CHORD_KEY_MAX characters, none a control character, that is not in
    UNBINDABLE_KEYS; no other field.
    """
    model_config = ConfigDict(extra="forbid", strict=True)

    key: str = Field(min_length=1, max_length=CHORD_KEY_MAX)
    ctrl: bool
    alt: bool
    meta: bool
    shift: bool

    @field_validator("key")
    @classmethod
    def _bindable(cls, v: str) -> str:
        if v in UNBINDABLE_KEYS:
            raise ValueError("this key cannot start a capture on its own")
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in v):
            raise ValueError("the key holds a control character")
        return v


class CaptureKeyUpdate(BaseModel):
    """The body of PUT /system/unit/capture-key: a chord, or null for the built-in default. Required."""
    model_config = ConfigDict(extra="forbid")

    capture_key: Optional[CaptureChord]


def _unit_body(db: Session) -> dict:
    """The GET /system/unit body: the unit mode's (app.core.unit_mode.as_api) and the release as `version`."""
    from app.core import unit_mode
    from app.core.version import release_version

    return {**unit_mode.as_api(db), "version": release_version()}


def get_unit(
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency),
):
    """The unit's mode and projects setting, for every role.

    `mode` is `offline`, `backup` or `fisqua`. `projectsEnabled` is the
    admin's setting; `projectsShown` is whether the interface shows
    projects, true only in offline mode with projects enabled.
    `defaultProjectId` is the project new volumes go into while projects
    are hidden, null until first needed. `prerequisites` lists, for
    `backup` and `fisqua`, the codes of what the configuration lacks for
    that mode (`offsite_not_configured`, `catalogue_dump_not_configured`,
    `fisqua_not_configured`); an empty list means the switch may be tried.
    A switch to fisqua also needs Fisqua to take the operators call.
    `keptVolumes` lists every volume Captua keeps on the unit (NEH-320) as
    {id, name, files}, `files` being the count it would copy offsite.
    `colourCardShots` is whether operators are asked for colour card shots
    (app.core.colour_card). `modeSetBy` is the username of the admin whose
    switch stored the current mode, and `modeSetAt` when it was stored (ISO
    8601, UTC, with its offset); `modeSetBy` is null for the mode the unit
    wrote itself at start-up, and both are null for a mode stored before
    they were recorded. `version` is the Captua release the unit runs
    (app.core.version.release_version).

    The testing account receives the same keys, with the mode and the
    projects setting (`mode`, `projectsEnabled`) only: `projectsShown` is
    true, since the account always works in its own projects and never in
    the default project, `defaultProjectId` is null and `prerequisites`
    and `keptVolumes` are empty, since they name or count real work, and
    `modeSetBy` is null, since it names an account of the unit.

    A quick-scan-only account (NEH-354) reads the unit for its capture key,
    and receives named keys only (_quick_scan_unit): a key added to
    unit_mode.as_api does not reach it, and nothing else is read for it.
    """
    from app.core.space_routes import QUICK_SCAN_ROLE
    from app.core.testing_space import TESTING_ROLE

    if current_user.role == QUICK_SCAN_ROLE:
        return _quick_scan_unit(db)
    body = _unit_body(db)
    if current_user.role == TESTING_ROLE:
        body = {**body, "projectsShown": True, "defaultProjectId": None, "prerequisites": [], "keptVolumes": [],
                "modeSetBy": None}
    return body


def _quick_scan_unit(db: Session) -> dict:
    """GET /system/unit for a quick-scan-only account: the capture key, and what the interface's unit state needs.

    The interface reads a unit state only with a mode and the two projects
    flags (unit-mode.ts, readUnitState); the account sees no project, so
    both flags are false. No volume, project, account or prerequisite is
    read.
    """
    from app.core import unit_mode

    return {"mode": unit_mode.mode(db), "projectsEnabled": False, "projectsShown": False,
            "captureKey": unit_mode.capture_key(db)}


def put_unit(
    payload: UnitUpdate,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Change the unit's mode, its projects setting, or both. Admin only.

    Returns the GET /system/unit body. A switch whose prerequisites are
    missing, or a switch to fisqua whose operators call (carrying the new
    mode) Fisqua does not take, is a 409 whose detail lists each problem
    as {code, message} (with `error` for `fisqua_unreachable`), and nothing
    changes: `offsite_held` while the offsite hold is in place, and
    `mode_changed` when another change was committed meanwhile. Switching down from fisqua tells Fisqua the new mode, best
    effort. `projectsEnabled` is stored in any mode, and matters only in
    offline mode. Each change is logged: `unit_mode_changed`,
    `unit_projects_changed`. A change of the stored mode records the admin
    and the time as `modeSetBy` and `modeSetAt`; any other change, or one
    that repeats the current mode, leaves them as they are.

    Leaving offline mode while volumes are kept on the unit (NEH-320) needs
    `keptVolumes`: absent, a 409 with the problem `kept_volumes_decision`
    and nothing changes; `include` releases every kept volume with the
    switch (`kept_volumes_released`); `keep` leaves them kept
    (`kept_volumes_kept`). Into offline, or with no kept volume, it is
    ignored.

    `defaultLanguage` (`es` or `en`) sets the unit's language, after any
    change of mode has been stored; logged `unit_default_language_changed`.
    `colourCardShots` (a JSON boolean) sets whether operators are asked for
    colour card shots (app.core.colour_card), after the language; logged
    `unit_colour_card_shots_changed`.
    """
    from app.core import unit_mode

    mode_fields = (payload.mode, payload.projectsEnabled, payload.keptVolumes)
    if any(v is not None for v in mode_fields) or (payload.defaultLanguage is None
                                                   and payload.colourCardShots is None):
        try:
            unit_mode.change(db, actor=current_user.username, mode=payload.mode,
                             projects_enabled=payload.projectsEnabled, kept=payload.keptVolumes)
        except unit_mode.ModeRefused as exc:
            raise HTTPException(status_code=409, detail=exc.detail())
    if payload.defaultLanguage is not None:
        unit_mode.set_default_language(db, payload.defaultLanguage, actor=current_user.username)
    if payload.colourCardShots is not None:
        unit_mode.set_colour_card_shots(db, payload.colourCardShots, actor=current_user.username)
    return _unit_body(db)


def put_capture_key(
    payload: CaptureKeyUpdate,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency),
):
    """Set the unit's capture key, or clear it with null for the built-in default. Admin and operator.

    The body is `{"capture_key": {key, ctrl, alt, meta, shift} | null}`
    (CaptureChord). Returns the GET /system/unit body; logged
    `unit_capture_key_changed` when the key changes.
    """
    from app.core import unit_mode

    chord = payload.capture_key.model_dump() if payload.capture_key is not None else None
    unit_mode.set_capture_key(db, chord, actor=current_user.username)
    return _unit_body(db)


# ---------------------------------------------------------------------------
# The unit's time zone (app.core.timezone; set through the helper's set-timezone)
# ---------------------------------------------------------------------------

_TIMEZONE_REFUSALS = {
    "unknown_zone": "This unit does not know that time zone.",
    "timezone_unavailable": "This unit's system helper cannot set the time zone.",
    "timezone_set_failed": "The time zone could not be changed.",
}


# Held across each PUT's read before, set, read after and audit entry, so that
# each entry's "from" and "to" are that request's own. The route is a plain
# def, which FastAPI runs on its thread pool, in the one uvicorn process the
# unit runs; a threading lock serialises those threads.
_timezone_lock = threading.Lock()


def _timezone_refused(code: str, status: int) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": _TIMEZONE_REFUSALS[code]})


class TimezoneUpdate(BaseModel):
    """The body of PUT /system/timezone: a zone name, a JSON string. Required."""
    model_config = ConfigDict(extra="forbid", strict=True)

    zone: str


def get_timezone(current_user: User = Depends(allow_read_only)):
    """The unit's time zone, for every role and the testing account.

    `zone` is the zone the unit is set to, read without root, or null when
    it cannot be read; `zones` is every name `timedatectl list-timezones`
    gives, empty when it cannot be read (app.core.timezone). `canSet` is
    true when the caller is an admin and the installed helper has the
    `set-timezone` verb.
    """
    from app.core import system_helper, timezone

    can_set = current_user.role == "admin" and system_helper.supports(system_helper.SET_TIMEZONE)
    return {"zone": timezone.current_zone(), "zones": timezone.zones(), "canSet": can_set}


def put_timezone(
    payload: TimezoneUpdate,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Set the unit's time zone through `sudo HELPER set-timezone <zone>`. Admin only.

    Refused, with nothing run, as 422 `unknown_zone` when `zone` is not in
    the list `timedatectl list-timezones` gives at the time of the request,
    and as 503 `timezone_unavailable` when the installed helper lacks the
    verb. A helper that exits non-zero is 500 `timezone_set_failed`; its
    output goes to the log and never into the response. On success the
    answer is {zone}, the zone read again after the set, and the change is
    logged `unit_timezone_changed` with the admin and `<before> -> <after>`.
    One PUT at a time reads, sets, reads again and logs (_timezone_lock).
    """
    from app.core import audit, system_helper, timezone

    if payload.zone not in timezone.zones():
        raise _timezone_refused("unknown_zone", 422)
    if not system_helper.supports(system_helper.SET_TIMEZONE):
        raise _timezone_refused("timezone_unavailable", 503)
    with _timezone_lock:
        before = timezone.current_zone()
        if not system_helper.run(system_helper.SET_TIMEZONE, payload.zone):
            raise _timezone_refused("timezone_set_failed", 500)
        after = timezone.current_zone()
        audit.log_event(db, level="INFO", category="system", action="unit_timezone_changed",
                        actor=current_user.username, detail=f"{before} -> {after}")
    return {"zone": after}
