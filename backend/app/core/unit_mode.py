"""The unit's mode and its projects setting (NEH-311, NEH-313): the one module that reads and writes unit_settings.

A unit runs in one mode, set by an admin (PUT /system/unit):

* `offline`: nothing leaves the scanner. No image upload, no catalogue
  dump, no call to Fisqua.
* `backup`: the images and the catalogue are copied to the bucket; no
  call to Fisqua.
* `fisqua`: all of that, and the link to Fisqua: handovers, status,
  decisions, the digitisation queue and the operators PUT. Volumes come
  from Fisqua's queue: operators may not create a volume, change its stem
  or reference code, or import a list (VOLUMES_FROM_FISQUA); an admin may,
  each logged as an override, and a code an admin gives is checked with
  Fisqua first (check_reference_code, contract 1.8).

The existing gates read the mode, so every caller follows it:
image_upload.run_image_upload and catalogue_backup.run_catalogue_backup
answer OFF_STATUS outside backup and fisqua, and fisqua_outbox's send and
poll and fisqua_queue's sync and operators PUT outside fisqua. Each run
reads the mode again between objects, sends, batches and decisions reads,
so a switch stops a run in progress before its next step; the transport
itself refuses every request outside fisqua mode
(fisqua_http.HttpFisquaTransport), but for the calls made here on purpose.
Freeing and mark-freed are refused in offline mode
(app.core.offsite_free); restore, the free dry run and the adopt commands,
which only read from the bucket, are not. Changing
mode changes no data: outbox rows, statuses and records stay as they are,
and unsent rows go out if the unit returns to fisqua. The offsite hold
file keeps its meaning in every mode.

**Starting mode.** The backend writes the row at start-up (initialise):
`fisqua` when all its prerequisites are met, else `backup` when all its
are, else `offline`, with projects off (inferred, which reads
prerequisites); logged `unit_mode_initialised` with the mode and why. Until a row exists (a unit not yet restarted on this
release, or a test), current() answers that inferred mode without
writing it. Anything that needs the row (a change, the default project)
writes it, with the same inference and the same log line.

**Switching.** `backup` needs offsite upload and the catalogue dump
configured, its age recipient included; `fisqua` needs those and Fisqua configured, and then an
operators PUT carrying `mode: fisqua` that Fisqua accepts, sent during the
switch. A missing prerequisite or a failed PUT refuses the switch
(ModeRefused, a 409 naming each problem) and nothing changes; so does
the offsite hold (`offsite_held`), and a change another admin committed
while this one was checked (`mode_changed`, never overwritten, so a lost
race cannot store fisqua without a PUT that carried it). Switching
down from fisqua sends the PUT once with the new mode, best effort: a
failure is logged and does not stop the switch. offline and backup have
no link, so a change between them sends nothing.

**Kept volumes** (NEH-320, app.core.kept_volumes). A volume created in
offline mode is kept on the unit: none of its images is copied offsite and
none of its manifests sent to Fisqua until an admin releases it. Leaving
offline mode while any is kept needs the admin's decision (`kept`, the
PUT's `keptVolumes`): `include` releases them all with the switch, `keep`
leaves them kept; without one the switch is refused
(`kept_volumes_decision`). as_api lists them as `keptVolumes`.

**Who set the mode** (NEH-373). The row records when the current mode was
stored (mode_set_at) and the admin whose switch stored it (mode_set_by):
change() writes both only when the stored mode changes, so another setting,
or a change that repeats the current mode, leaves them as they are. The row
written at start-up records the time and no username (the unit itself). A
unit whose mode was stored before the columns existed holds null in both.
In as_api as `modeSetBy` and `modeSetAt` (ISO 8601, UTC, with its offset),
null when unknown.

**Projects.** Shown only in `offline` mode with projects_enabled on; the
setting is stored in any mode. While they are hidden every new volume goes
into the unit's default project (default_project): the stored one, else
the only project when there is exactly one, else a project named
`default`, created if there is none; the choice is stored and logged
`default_project_set`. Nothing moves an existing volume.

**Language and capture key** (NEH-336). The unit's language
(default_language, `es` until set) is read publicly through GET
/auth/setup/status, and written by the registration that creates the first
account (store_default_language, in that registration's transaction) and
by an administrator (set_default_language), logged
`unit_default_language_changed`. The capture key (capture_key, null for the
frontend's built-in default) is one chord, validated by
app.api.system.CaptureChord, written by an administrator or an operator
(set_capture_key), logged `unit_capture_key_changed`. Both are in as_api.

**Colour card shots** (NEH-340). Whether operators are asked for colour
card shots (colour_card_shots, app.core.colour_card) is off on a unit that
updates to the release that adds it, and turned on by the registration that
creates the first account (store_colour_card_shots, in that registration's
transaction), so a newly set-up unit asks. An administrator changes it
(set_colour_card_shots); each change is logged
`unit_colour_card_shots_changed`. In as_api as `colourCardShots`.

**Fisqua lookups.** The reference code check (check_reference_code) and the
description search (search_descriptions), which an admin's code and the
volume form ask of Fisqua in fisqua mode, are in app.core.fisqua_lookup; the
problem codes and messages their refusals carry are defined here.

Version: 0.5.0
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import fisqua_contract as fc
from app.core import kept_volumes
from app.core import offsite_hold

logger = logging.getLogger(__name__)

OFFLINE, BACKUP, FISQUA = "offline", "backup", "fisqua"
MODES = (OFFLINE, BACKUP, FISQUA)
# The status a gated run answers when the mode turns it off.
OFF_STATUS = "off_in_this_mode"
DEFAULT_PROJECT_NAME = "default"
ROW_ID = 1

# Problem codes.
OFFSITE_NOT_CONFIGURED = "offsite_not_configured"
CATALOGUE_DUMP_NOT_CONFIGURED = "catalogue_dump_not_configured"
FISQUA_NOT_CONFIGURED = "fisqua_not_configured"
FISQUA_UNREACHABLE = "fisqua_unreachable"
FISQUA_NO_LOOKUP = "fisqua_no_lookup"
UNKNOWN_REFERENCE_CODE = "unknown_reference_code"
VOLUMES_FROM_FISQUA = "volumes_from_fisqua"
STEM_REQUIRED = "stem_required"
OFFSITE_HELD = "offsite_held"
MODE_CHANGED = "mode_changed"

PREREQUISITE_MESSAGES = {
    OFFSITE_NOT_CONFIGURED: "Offsite upload is not configured on this unit (remote and tenant).",
    CATALOGUE_DUMP_NOT_CONFIGURED: "The offsite catalogue dump is not configured on this unit.",
    FISQUA_NOT_CONFIGURED: "The link to Fisqua is not configured on this unit (environment, token and tenant).",
    FISQUA_UNREACHABLE: "Fisqua did not take the unit's new mode: the operators call failed.",
    OFFSITE_HELD: "The offsite hold is in place, so nothing can be sent to Fisqua until it is removed.",
    MODE_CHANGED: "The unit's settings were changed by someone else meanwhile; read them again and retry.",
    kept_volumes.KEPT_VOLUMES_DECISION: kept_volumes.KEPT_VOLUMES_DECISION_MESSAGE,
}
# What an admin leaving offline mode decides for the kept volumes (NEH-320).
KEPT_INCLUDE, KEPT_KEEP = "include", "keep"
STEM_REQUIRED_MESSAGE = "In Fisqua mode a volume's file name stem is its Fisqua reference code, so it cannot be empty."

VOLUMES_FROM_FISQUA_MESSAGE = (
    "In Fisqua mode, volumes come from Fisqua's queue. Only an admin can create a volume, change its "
    "file name stem or reference code, or import a list."
)
_LIST_INSTEAD = "A list file exported from Fisqua can be imported instead."
UNKNOWN_REFERENCE_CODE_MESSAGE = "Fisqua has no description with the reference code {code} in this workspace."
FISQUA_NO_LOOKUP_MESSAGE = "This Fisqua cannot check reference codes (contract 1.8). " + _LIST_INSTEAD
FISQUA_UNREACHABLE_MESSAGE = "Fisqua could not be reached to check the reference code {code}. " + _LIST_INSTEAD

# The description search (contract 1.10): its problem codes beside the
# lookup's, and its messages. The form shows its own text for each.
QUERY_TOO_SHORT = "query_too_short"
RATE_LIMITED = "rate_limited"
SEARCH_MESSAGES = {
    OFF_STATUS: "The unit is not in Fisqua mode, so Fisqua's descriptions cannot be searched.",
    FISQUA_NOT_CONFIGURED: PREREQUISITE_MESSAGES[FISQUA_NOT_CONFIGURED],
    QUERY_TOO_SHORT: f"A search needs at least {fc.SEARCH_MIN_CHARS} characters.",
    RATE_LIMITED: "Too many calls to Fisqua in the last minute; search again shortly.",
    FISQUA_UNREACHABLE: "Fisqua could not be reached to search its descriptions. The exact reference code can "
                        "still be typed.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UnitState:
    mode: str
    projects_enabled: bool
    default_project_id: Optional[int]

    @property
    def projects_shown(self) -> bool:
        return self.mode == OFFLINE and self.projects_enabled


def inferred() -> tuple[str, str]:
    """The mode the unit's configuration implies, and why.

    The first of fisqua, backup and offline whose prerequisites are all met,
    read from prerequisites() itself, so a unit with no stored mode never
    starts in a mode a switch to it would refuse. offline has none.
    """
    missing = prerequisites()
    if not missing[FISQUA]:
        return FISQUA, "Fisqua, offsite upload and the catalogue dump are configured"
    if not missing[BACKUP]:
        return BACKUP, "offsite upload and the catalogue dump are configured and Fisqua is not"
    return OFFLINE, "backup mode lacks " + ", ".join(missing[BACKUP])


def _row(db: Session, lock: bool = False):
    from app.models.unit_settings import UnitSettings

    query = db.query(UnitSettings).filter(UnitSettings.id == ROW_ID)
    if lock:
        query = query.with_for_update()
    return query.first()


def _state(row) -> UnitState:
    """The settings of `row`, or, for None, the inferred mode with projects off."""
    if row is None:
        return UnitState(inferred()[0], False, None)
    return UnitState(row.mode, bool(row.projects_enabled), row.default_project_id)


def current(db: Session) -> UnitState:
    """The stored settings, or, with no row yet, the inferred mode with projects off (nothing written)."""
    return _state(_row(db))


def mode(db: Session) -> str:
    return current(db).mode


def mode_for_insert(db: Session) -> str:
    """The stored mode with the settings row taken FOR SHARE, in the caller's transaction (NEH-320).

    For a writer whose insert depends on the mode (a new volume's
    kept_on_unit and Fisqua-mode gates): read in the transaction that
    commits the insert, so a change of mode (change(), which takes the row
    FOR UPDATE) either commits before this read or waits for the insert's
    commit. Lock order: unit_settings, then volumes, as change() takes
    them. With no row yet, the inferred mode, and nothing is locked.
    """
    from app.models.unit_settings import UnitSettings

    row = (db.query(UnitSettings).filter(UnitSettings.id == ROW_ID)
           .with_for_update(read=True).populate_existing().first())
    return row.mode if row is not None else inferred()[0]


class ModeChangedDuringWrite(Exception):
    """The mode a write was decided under changed before its insert committed (mode_for_insert)."""

    def detail(self) -> dict:
        return {"code": MODE_CHANGED, "message": PREREQUISITE_MESSAGES[MODE_CHANGED]}


def offsite_on(db: Session) -> bool:
    """Whether images and the catalogue go to the bucket (backup and fisqua)."""
    return mode(db) in (BACKUP, FISQUA)


def link_on(db: Session) -> bool:
    """Whether the unit calls Fisqua (fisqua mode only)."""
    return mode(db) == FISQUA


def off(db: Session) -> dict:
    """What a gated run answers when the mode turns it off."""
    return {"status": OFF_STATUS, "mode": mode(db)}


def _recipient_valid() -> bool:
    """Whether the catalogue dump's age recipient is set and valid (catalogue_backup.dump_recipient; no side effect)."""
    from app.core import catalogue_backup

    try:
        catalogue_backup.dump_recipient()
    except catalogue_backup.BackupError:
        return False
    return True


def prerequisites() -> dict:
    """The missing prerequisites of `backup` and `fisqua`, as codes, from the configuration alone (no call)."""
    from app.core import catalogue_backup, fisqua_outbox, image_upload_keys

    backup = []
    if not image_upload_keys.is_enabled():
        backup.append(OFFSITE_NOT_CONFIGURED)
    if not catalogue_backup.is_configured() or not _recipient_valid():
        backup.append(CATALOGUE_DUMP_NOT_CONFIGURED)
    fisqua = list(backup)
    if not fisqua_outbox.fisqua_configured():
        fisqua.append(FISQUA_NOT_CONFIGURED)
    return {BACKUP: backup, FISQUA: fisqua}


def _iso_utc(value: Optional[datetime]) -> Optional[str]:
    """A stored naive UTC time as ISO 8601 with its offset (`+00:00`), or None."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def as_api(db: Session) -> dict:
    """The GET /system/unit body.

    The mode, the projects setting and who set the mode come from one read
    of the row, so a switch committed meanwhile cannot pair one mode with
    another switch's admin and time.
    """
    row = _row(db)
    state = _state(row)
    set_by, set_at = (row.mode_set_by, row.mode_set_at) if row is not None else (None, None)
    return {
        "mode": state.mode,
        "projectsEnabled": state.projects_enabled,
        "projectsShown": state.projects_shown,
        "defaultProjectId": state.default_project_id,
        "prerequisites": prerequisites(),
        # NEH-320: the volumes Captua keeps on the unit, {id, name, files}.
        "keptVolumes": kept_volumes.kept_volumes(db),
        "defaultLanguage": default_language(db),
        "captureKey": capture_key(db),
        "colourCardShots": colour_card_shots(db),
        # NEH-373: null when unknown (a mode stored before the columns existed).
        "modeSetBy": set_by,
        "modeSetAt": _iso_utc(set_at),
    }


# ---------------------------------------------------------------------------
# Writing the row
# ---------------------------------------------------------------------------

def _log_in_session(db: Session, action: str, detail: str, actor: Optional[str] = None,
                    level: str = "INFO", subject: Optional[str] = None) -> None:
    """A system_logs row added to `db`, committed with the caller's change (audit.log_event commits at once)."""
    from app.models.system_log import SystemLog

    db.add(SystemLog(level=level, category="system", action=action,
                     actor=actor[:150] if actor else None,
                     subject=subject[:300] if subject else None,
                     detail=detail[:500] if detail else None))


def _new_row(db: Session):
    from app.models.unit_settings import UnitSettings

    initial, why = inferred()
    now = _now()
    row = UnitSettings(id=ROW_ID, mode=initial, projects_enabled=False, updated_at=now,
                       mode_set_at=now, mode_set_by=None)
    db.add(row)
    _log_in_session(db, "unit_mode_initialised", f"{initial}: {why}")
    logger.info("Unit mode initialised to %s: %s", initial, why)
    return row


def initialise() -> Optional[str]:
    """Write the row at start-up when there is none. Returns the mode written, or None when one existed.

    On its own session, committed. Two writers cannot both insert row 1:
    the loser's IntegrityError is taken as "already written".
    """
    from app.core.db import SessionLocal

    db = SessionLocal()
    try:
        if _row(db) is not None:
            return None
        row = _new_row(db)
        written = row.mode
        db.commit()
        return written
    except IntegrityError:
        db.rollback()
        return None
    finally:
        db.close()


def _ensure_row(db: Session):
    """The row under FOR UPDATE, inserted (and logged) when missing. Not committed.

    For callers holding no uncommitted change of their own: a concurrent
    insert of row 1 is recovered by a rollback and a second read.
    """
    row = _row(db, lock=True)
    if row is not None:
        return row
    _new_row(db)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        row = _row(db, lock=True)
        if row is None:
            raise
        return row
    return _row(db, lock=True)


class ModeRefused(Exception):
    """A switch refused; `problems` is a list of {code, message[, error]}."""

    def __init__(self, target: str, problems: list):
        super().__init__(target)
        self.target = target
        self.problems = problems

    def detail(self) -> dict:
        return {"message": f"The unit cannot switch to {self.target} mode.", "problems": self.problems}


def _problem(code: str, error: Optional[str] = None) -> dict:
    problem = {"code": code, "message": PREREQUISITE_MESSAGES[code]}
    if error is not None:
        problem["error"] = error
    return problem


def change(db: Session, *, actor: str, mode: Optional[str] = None,
           projects_enabled: Optional[bool] = None, kept: Optional[str] = None,
           transport=None) -> UnitState:
    """Apply an admin's change; commits, and logs unit_mode_changed / unit_projects_changed.

    A change of the stored mode records `actor` and the time as who set
    it (mode_set_by, mode_set_at); one that leaves the mode as it was does
    not, though updated_by and updated_at move with every call.

    Raises ModeRefused, with nothing changed, when the new mode's
    prerequisites are missing or, for fisqua, the operators PUT carrying it
    fails. The caller holds no uncommitted change.

    Leaving offline mode while Captua keeps volumes on the unit (NEH-320,
    app.core.kept_volumes) needs `kept`: without it the switch is refused
    (`kept_volumes_decision`, with any missing prerequisite in the same
    refusal) before any call to Fisqua; `include` releases every kept
    volume in the transaction that stores the mode, logged
    `kept_volumes_released` with their count and ids; `keep` leaves them
    kept, logged `kept_volumes_kept` with their count. Into offline, or with
    no kept volume, `kept` is ignored. A refusal for any reason leaves the
    flags as they were. The check for kept volumes runs again once the
    settings row is held FOR UPDATE (_ensure_row): a creation in offline
    mode, a keep and a release all take that row FOR SHARE first, so a kept
    volume committed after the first check is seen there and refuses the
    switch, and none can commit until the switch does.

    When Fisqua was told a mode that is then not stored (the change lost a
    race, `mode_changed`, or its commit failed), the mode actually stored is
    sent at once, best effort, and the outcome logged `unit_mode_resent`.
    """
    from app.core import fisqua_queue

    if mode is not None and mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    # From the PUT to the commit (or the rollback and resend) under the lock
    # the regular operators send takes, so no body with the old mode can
    # follow this change's PUT. Lock order: _operators.lock, then the
    # unit_settings row lock (_ensure_row); see fisqua_queue._operators.
    with fisqua_queue._operators.lock:
        before = current(db)
        target = before.mode if mode is None else mode
        unsent = None
        told = None  # the mode Fisqua accepted in this change, if any
        leaving_offline = target != before.mode and before.mode == OFFLINE
        if kept is not None and kept not in (KEPT_INCLUDE, KEPT_KEEP):
            raise ValueError(f"unknown kept volumes decision {kept!r}")
        if target != before.mode:
            _refuse_missing(db, target, leaving_offline and kept is None)
            told, unsent = _tell_fisqua(db, before.mode, target, transport)
        try:
            old_mode, old_projects, new_projects = _store_change(
                db, before, target, actor=actor, projects_enabled=projects_enabled, kept=kept,
                leaving_offline=leaving_offline, told=told, transport=transport)
        except ModeRefused:
            raise
        except Exception:
            db.rollback()
            _resend_stored(db, told, actor, transport)
            raise
    _log_change(db, actor, old_mode, target, unsent, old_projects, new_projects)
    return current(db)


def _refuse_missing(db: Session, target: str, decision_needed: bool) -> None:
    """ModeRefused with every missing prerequisite of `target`, and kept_volumes_decision when one is needed
    and a volume is kept."""
    missing = prerequisites()[target] if target in (BACKUP, FISQUA) else []
    problems = [_problem(code) for code in missing]
    if decision_needed and _any_kept(db):
        problems.append(_problem(kept_volumes.KEPT_VOLUMES_DECISION))
    if problems:
        raise ModeRefused(target, problems)


def _tell_fisqua(db: Session, mode_before: str, target: str, transport) -> tuple[Optional[str], Optional[str]]:
    """Send Fisqua the operators with the new mode, under the lock change holds.

    Returns (the mode Fisqua accepted, the error of a send that failed).

    Into fisqua mode the send must succeed (ModeRefused fisqua_unreachable
    otherwise) and is refused while the off-site link is held; out of fisqua
    mode it is best effort, before the link stops. Any other switch sends nothing.
    """
    from app.core import fisqua_queue

    if target == FISQUA:
        if offsite_hold.held("switch to fisqua mode"):
            raise ModeRefused(target, [_problem(OFFSITE_HELD)])
        ok, error = fisqua_queue.send_operators_with_mode(db, FISQUA, transport=transport,
                                                              lock_held=True)
        if not ok:
            raise ModeRefused(target, [_problem(FISQUA_UNREACHABLE, error)])
        return FISQUA, None
    if mode_before == FISQUA:
        # Before the link stops; best effort.
        ok, error = fisqua_queue.send_operators_with_mode(db, target, transport=transport,
                                                              lock_held=True)
        if ok:
            return target, None
        logger.warning("Fisqua was not told the unit's new mode %s (%s); the switch goes ahead",
                       target, error)
        return None, error
    return None, None


def _store_change(db: Session, before: UnitState, target: str, *, actor: str, projects_enabled: Optional[bool],
                  kept: Optional[str], leaving_offline: bool, told: Optional[str], transport) -> tuple:
    """Write the change to the settings row held FOR UPDATE and commit.

    Returns (old mode, old projects flag, new projects flag).

    ModeRefused, rolled back and the stored mode resent to Fisqua, when the
    row no longer holds `before` or a kept volume committed since the first check.
    """
    row = _ensure_row(db)
    old_mode, old_projects = row.mode, bool(row.projects_enabled)
    if (old_mode, old_projects) != (before.mode, before.projects_enabled):
        # Committed by another change since `before` was read: the checks
        # and the PUT above were for a state that no longer holds.
        db.rollback()
        _resend_stored(db, told, actor, transport)
        raise ModeRefused(target, [_problem(MODE_CHANGED)])
    if leaving_offline and kept is None and _any_kept(db):
        # A volume created in offline mode committed after the first
        # check and before this lock (creation holds the row FOR
        # SHARE through its insert, so none can commit from here on).
        db.rollback()
        _resend_stored(db, told, actor, transport)
        raise ModeRefused(target, [_problem(kept_volumes.KEPT_VOLUMES_DECISION)])
    if target != old_mode:
        row.mode = target
        row.mode_set_at = _now()
        row.mode_set_by = actor
    if projects_enabled is not None:
        row.projects_enabled = bool(projects_enabled)
    if leaving_offline and kept is not None:
        _decide_kept(db, kept, actor)
    row.updated_at = _now()
    row.updated_by = actor
    new_projects = bool(row.projects_enabled)
    db.commit()
    return old_mode, old_projects, new_projects


def _log_change(db: Session, actor: str, old_mode: str, target: str, unsent: Optional[str], old_projects: bool,
                new_projects: bool) -> None:
    """Log unit_mode_changed for a new mode, WARN when Fisqua was not told, and unit_projects_changed for a new flag."""
    from app.core import audit

    if old_mode != target:
        detail = f"{old_mode} -> {target}"
        if unsent is not None:
            detail += f"; Fisqua not told: {unsent}"
        audit.log_event(db, level="WARN" if unsent else "INFO", category="system",
                        action="unit_mode_changed", actor=actor, detail=detail)
    if old_projects != new_projects:
        audit.log_event(db, level="INFO", category="system", action="unit_projects_changed", actor=actor,
                        detail=f"projects_enabled {old_projects} -> {new_projects}")


def _any_kept(db: Session) -> bool:
    """Whether any volume but a testing one is kept: testing volumes are kept for good and ask for no decision."""
    from app.models.volume import Volume

    return (db.query(Volume.id)
            .filter(Volume.kept_on_unit.is_(True), Volume.testing.is_(False))
            .first() is not None)


DETAIL_MAX = 500  # system_logs.detail, as _log_in_session cuts it


def released_detail(ids: list) -> str:
    """The kept_volumes_released detail: the count and the ids, within DETAIL_MAX.

    When every id does not fit, as many as fit, then `…` and the number left out.
    """
    head = f"{len(ids)} volume(s) included on leaving offline mode: ids "
    full = head + ", ".join(str(i) for i in ids)
    if len(full) <= DETAIL_MAX:
        return full
    shown: list = []
    for i in ids:
        tail = f" … {len(ids) - len(shown) - 1} more"
        candidate = head + ", ".join(str(x) for x in shown + [i]) + tail
        if len(candidate) > DETAIL_MAX:
            break
        shown.append(i)
    return head + ", ".join(str(x) for x in shown) + f" … {len(ids) - len(shown)} more"


def _decide_kept(db: Session, kept: str, actor: Optional[str]) -> None:
    """The admin's decision for the kept volumes, in the caller's transaction (not committed).

    The kept rows are locked FOR NO KEY UPDATE in ascending id order (the row lock
    is taken above the sort) before the UPDATE that releases them, so the
    include locks volume rows in the order keep(), release(),
    lock_for_reparent and refuse_kept_move take them (app.core.kept_volumes,
    "Lock order"). It holds the unit_settings row first, which none of
    those take, so that lock cannot close a cycle either.

    Testing volumes (app.core.testing_space) are not among them: they stay
    kept whatever the decision, and are neither locked nor counted.
    """
    from app.models.volume import Volume

    ids = [cid for (cid,) in db.query(Volume.id)
           .filter(Volume.kept_on_unit.is_(True), Volume.testing.is_(False))
           .order_by(Volume.id).with_for_update(key_share=True).all()]
    if not ids:
        return
    if kept == KEPT_INCLUDE:
        (db.query(Volume).filter(Volume.id.in_(ids))
         .update({Volume.kept_on_unit: False}, synchronize_session=False))
        _log_in_session(db, "kept_volumes_released", released_detail(ids), actor=actor)
        logger.info("Leaving offline mode: %d kept volume(s) released", len(ids))
    else:
        _log_in_session(db, "kept_volumes_kept",
                        f"{len(ids)} volume(s) kept on the unit on leaving offline mode", actor=actor)


def _resend_stored(db: Session, told: Optional[str], actor: Optional[str], transport=None) -> None:
    """After a change that told Fisqua `told` and then stored nothing: send the stored mode. Never raises."""
    from app.core import audit, fisqua_queue

    if told is None:
        return
    try:
        stored = current(db).mode
        db.rollback()
    except Exception:
        db.rollback()
        logger.exception("Reading the unit's mode after a failed change raised; Fisqua may show %s", told)
        return
    if stored == told:
        return
    # The caller, change(), holds _operators.lock.
    ok, error = fisqua_queue.send_operators_with_mode(db, stored, transport=transport, lock_held=True)
    detail = f"Fisqua was told {told}, which was not stored; sent {stored}"
    if ok:
        logger.info("%s", detail)
    else:
        detail = f"Fisqua was told {told}, which was not stored; {stored} not sent: {error}"
        logger.warning("%s", detail)
    audit.log_event(db, level="INFO" if ok else "WARN", category="system", action="unit_mode_resent",
                    actor=actor, detail=detail)


# ---------------------------------------------------------------------------
# The unit's language and capture key (NEH-336)
# ---------------------------------------------------------------------------

def default_language(db: Session) -> str:
    """The unit's language, `es` or `en`; with no row yet, the default. Reads only."""
    from app.models.unit_settings import DEFAULT_LANGUAGE

    row = _row(db)
    return row.default_language if row is not None and row.default_language else DEFAULT_LANGUAGE


def capture_key(db: Session) -> Optional[dict]:
    """The unit's capture chord, or None for the frontend's built-in default. Reads only."""
    row = _row(db)
    return row.capture_key if row is not None else None


def lock_for_first_account(db: Session) -> None:
    """Take the row FOR UPDATE (inserting it when missing) before the first account is counted again. Not committed.

    app.api.auth.register holds it until the first account commits, so a
    first registration in another process waits and then counts that
    account. The caller holds no uncommitted change (_ensure_row).
    """
    _ensure_row(db)


def store_default_language(db: Session, language: str, actor: Optional[str]) -> None:
    """Write the unit's language to the row lock_for_first_account holds; committed with the caller's change."""
    from app.models.unit_settings import LANGUAGES

    if language not in LANGUAGES:
        raise ValueError(f"unknown language {language!r}")
    row = _row(db, lock=True)
    if row.default_language == language:
        return
    _log_in_session(db, "unit_default_language_changed", f"{row.default_language} -> {language}", actor=actor)
    row.default_language = language
    row.updated_at = _now()
    row.updated_by = actor


def set_default_language(db: Session, language: str, actor: str) -> None:
    """An administrator's change of the unit's language; commits."""
    _ensure_row(db)
    store_default_language(db, language, actor)
    db.commit()


def set_capture_key(db: Session, chord: Optional[dict], actor: str) -> None:
    """Store the unit's capture chord (None for the built-in default); commits, logged when it changes.

    `chord` has been validated (app.api.system.CaptureChord).
    """
    row = _ensure_row(db)
    if row.capture_key == chord:
        db.commit()
        return
    _log_in_session(db, "unit_capture_key_changed",
                    "built-in default" if chord is None else f"set to {chord}", actor=actor)
    row.capture_key = chord
    row.updated_at = _now()
    row.updated_by = actor
    db.commit()


# ---------------------------------------------------------------------------
# Colour card shots (NEH-340, app.core.colour_card)
# ---------------------------------------------------------------------------

def colour_card_shots(db: Session) -> bool:
    """Whether operators are asked for colour card shots; False with no row yet. Reads only."""
    row = _row(db)
    return bool(row.colour_card_shots) if row is not None else False


def store_colour_card_shots(db: Session, on: bool, actor: Optional[str]) -> None:
    """Write the setting to the row the caller holds FOR UPDATE; committed with the caller's change, logged when it changes."""
    row = _row(db, lock=True)
    if bool(row.colour_card_shots) == bool(on):
        return
    _log_in_session(db, "unit_colour_card_shots_changed", "on" if on else "off", actor=actor)
    row.colour_card_shots = bool(on)
    row.updated_at = _now()
    row.updated_by = actor


def set_colour_card_shots(db: Session, on: bool, actor: str) -> None:
    """An administrator's change of the setting; commits."""
    _ensure_row(db)
    store_colour_card_shots(db, on, actor)
    db.commit()


# ---------------------------------------------------------------------------
# The testing space's settings (app.core.testing_space)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TestingSettings:
    enabled: bool
    user_id: Optional[int]
    expiry_days: int
    reserve_gb: int


def _testing_settings(row) -> TestingSettings:
    from app.models.unit_settings import DEFAULT_TESTING_EXPIRY_DAYS, DEFAULT_TESTING_RESERVE_GB

    if row is None:
        return TestingSettings(False, None, DEFAULT_TESTING_EXPIRY_DAYS, DEFAULT_TESTING_RESERVE_GB)
    return TestingSettings(bool(row.testing_enabled), row.testing_user_id, row.testing_expiry_days,
                           row.testing_reserve_gb)


def testing_settings(db: Session) -> TestingSettings:
    """The stored testing settings, or, with no row yet, the space off with the default expiry and reserve. Reads only."""
    return _testing_settings(_row(db))


def lock_testing_settings(db: Session) -> TestingSettings:
    """The testing settings with the row FOR UPDATE, the row inserted (and logged) when missing. Not committed.

    For app.core.testing_space's changes, taken before the testing account
    is read, so two changes of the space or its account run one after the
    other. The caller holds no uncommitted change of its own (_ensure_row).
    """
    return _testing_settings(_ensure_row(db))


def store_testing_settings(db: Session, *, actor: Optional[str], enabled: bool, user_id: Optional[int],
                           expiry_days: int, reserve_gb: int) -> None:
    """Write the testing settings to the row lock_testing_settings holds; committed with the caller's change."""
    row = _row(db, lock=True)
    if (bool(row.testing_enabled), row.testing_user_id, row.testing_expiry_days, row.testing_reserve_gb) == (
            bool(enabled), user_id, expiry_days, reserve_gb):
        return
    row.testing_enabled = bool(enabled)
    row.testing_user_id = user_id
    row.testing_expiry_days = expiry_days
    row.testing_reserve_gb = reserve_gb
    row.updated_at = _now()
    row.updated_by = actor


# ---------------------------------------------------------------------------
# The default project
# ---------------------------------------------------------------------------

def stored_default_project(db: Session):
    """The stored default project, or None when none is stored, its row is gone or it is a testing project. Reads only."""
    from app.models.project import Project

    project_id = current(db).default_project_id
    project = db.get(Project, project_id) if project_id is not None else None
    return project if project is not None and not project.testing else None


def default_project(db: Session, actor: Optional[str]):
    """The project new volumes go into while projects are hidden: (project, created now). Commits.

    Never a testing project (app.core.testing_space): a stored one that is
    testing is passed over, and testing projects are not counted. The
    stored one when it exists; else the only project when there is
    exactly one; else the project an import of a list named `default` would
    use, created when there is none (list_import._project_for, under the
    shared project lock, with no admin needed). The choice is stored and
    logged default_project_set. Raises what _project_for raises:
    ProjectLockUnavailable, or ListRefused when `default` would be a
    volume's stem directory. The caller holds no uncommitted change.
    """
    from app.core import list_import
    from app.models.project import Project

    row = _ensure_row(db)
    if row.default_project_id is not None:
        project = db.get(Project, row.default_project_id)
        if project is not None and not project.testing:
            db.commit()
            return project, False
    db.commit()

    projects = db.query(Project).filter(Project.testing.is_(False)).order_by(Project.id).limit(2).all()
    created = False
    if len(projects) == 1:
        project, how = projects[0], "the unit's only project"
    else:
        project, created = list_import._project_for(db, DEFAULT_PROJECT_NAME, actor, True)
        how = "created" if created else f"the existing project named {DEFAULT_PROJECT_NAME}"
    project_id, project_name = project.id, project.name

    row = _ensure_row(db)
    if row.default_project_id is not None and row.default_project_id != project_id:
        chosen = db.get(Project, row.default_project_id)
        if chosen is not None and not chosen.testing:
            # Another request stored one meanwhile; that one stands.
            db.commit()
            return chosen, False
    row.default_project_id = project_id
    row.updated_at = _now()
    _log_in_session(db, "default_project_set", f"project {project_id} ({how})", actor=actor,
                    subject=project_name)
    db.commit()
    return db.get(Project, project_id), created


# ---------------------------------------------------------------------------
# The transport for a change of mode, and the mode read on its own session
# ---------------------------------------------------------------------------

def get_transport():
    """The transport for the calls a change of mode makes on purpose (a seam for tests).

    It bypasses the transport's mode gate (fisqua_http.HttpFisquaTransport):
    the switch PUT to fisqua, the down-switch PUT, and the resend of the
    stored mode. Nothing else asks for a bypass; the 1.8 lookup uses
    get_lookup_transport, which keeps the gate.
    """
    from app.core import fisqua_outbox

    return fisqua_outbox.get_transport(bypass_mode=True)


def stored_mode_now() -> Optional[str]:
    """The stored (or inferred) mode, read on a session of its own; None when it cannot be read."""
    from app.core.db import SessionLocal

    try:
        db = SessionLocal()
    except Exception:
        logger.exception("The unit's mode could not be read; Fisqua is not called")
        return None
    try:
        return mode(db)
    except Exception:
        logger.exception("The unit's mode could not be read; Fisqua is not called")
        return None
    finally:
        db.close()
