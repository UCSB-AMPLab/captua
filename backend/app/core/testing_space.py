"""The testing space (NEH-391): testing work beside the real work, on a unit linked to Fisqua.

A unit may hold testing projects and testing volumes (`projects.testing`,
`volumes.testing`) and one shared testing account, the one user with
the role `testing`. What holds now, whatever route reaches them:

* `testing` is set at insert and never changes; a volume's is its
  project's, or its parent's (app.models.volume,
  _a_volume_follows_its_project_or_parent).
* A testing volume is always kept on the unit (check_volume_testing_kept,
  and the ORM guard on kept_on_unit), so none of its images is copied
  offsite and none of its manifests is sent to Fisqua (app.core.kept_volumes).
* It is never released into real work: kept_volumes.release and keep refuse
  it (`testing_volume`, 409), and the switch out of offline mode with
  `keptVolumes: include` leaves it kept. It is not one of the kept volumes
  the unit lists or counts (kept_volumes.kept_volumes, the kept counts in
  image_upload_status.unit_upload_summary), and it calls for no kept-volumes
  decision on that switch (unit_mode._any_kept).
* Nothing moves between testing and real work: every route that changes a
  record's volume or project, or a volume's parent or project, calls
  refuse_cross_space (`cross_space`, 409). A record in no project and no
  volume is real work, so taking one out of a testing project is a
  crossing too. POST /volumes/ reads the new volume's space before
  any Fisqua lookup, and a testing volume is kept, so it is not looked up.
* Testing work has a namespace of its own: a testing project's stored
  name, and a testing volume's file name stem and reference code, begin
  with app.core.project_names.TESTING_PREFIX, and no real project's name
  or directory name, and no real volume's stem or reference code, does
  (app.models.project and app.models.volume, `name_reserved` and
  `testing_name_required`). So no testing directory under the projects
  root is ever a real project's or volume's, and the space of a capture
  manifest is read from its directory's name alone (manifest_filter). No
  caller types or reads the prefix: every response gives a project's
  display name (Project.display_name), and a name a caller sends for a
  testing project is stored with the prefix (stored_project_name). The
  export's bag and everything written to disk or sent outside keep the
  stored name. Real work never looks a testing project up by name
  (unit_mode.default_project, list_import._find_project).
* The testing account never sets or changes a volume's file name stem or
  reference code (`testing_volume_codes`, 409, POST /volumes/ and
  PATCH /volumes/{id}). Every testing volume's stem is given by the
  backend from the reserved series, TESTING_PREFIX and its id (series_stem),
  and it has no reference code.
* The `testing` role is in no role allowlist. The account reaches only the
  routes app.core.space_routes admits it to (the one RoleChecker in
  app.api.auth, and app.api.space.enforce_space on every router), and on
  them only testing material. Operators and reviewers never reach testing
  material, and administrators reach it by id only on the routes marked
  for it: anything else is answered 404 `not_found`, as if it did not
  exist (space_of). Every list and count route lists the caller's space
  (scope_query); an administrator lists testing material with
  `space=testing`. It is never in the operators sent to
  Fisqua (fisqua_queue.operators_body takes admins and operators only).
  The role is never given or taken away through PATCH
  /auth/users/{id}/role, and the account is not deactivated, deleted or
  given a new password through the ordinary user routes, nor made a
  project's member
  (refuse_testing_account, `testing_account`): it is managed through the
  unit's testing settings only.
* An admin manages the space and the account through GET and PUT
  /system/testing and PATCH /system/testing/account (as_api, change,
  change_account), in every unit mode. _write_account is the one writer of
  the account's row: it creates it, renames it, gives it a password and
  makes it active or inactive. Switching the space off makes the account
  inactive, and a new password or a switch-off raises its token_version,
  so app.api.auth refuses every token issued before, also once the space
  is on again; the testing projects, volumes and files stay as they are.
  None of these changes sends the unit's users to Fisqua.

Removing testing files deletes exactly the files the testing rows name and
no others (_row_files, _remove_named_files): for each image row being
removed, its master (the capture backends in capture/backends, the upload in
app.api.records.add_image_to_record), a RAW master's `_preview.jpg`
(app.core.paths.preview_sidecar_of; the CHDK and gphoto2 backends), any
other master's `.raw` raw buffer unless another row owns it
(app.core.paths.raw_sidecar_of; Picamera2Backend), the `.part` name
capture.utils.atomic_write writes each of those under, the row's
thumbnail (app.core.thumbnail.generate_thumbnail, app.core.rebuild_volume)
and its reduced preview (app.core.paths.reduced_preview_of);
and in each testing directory, the manifests capture.manifestHandler writes,
by their names (`metadata/manifest.jsonl`, `manifest.jsonl.part`,
`project_manifest.jsonl`). Removal deletes those files, which the rows and
the directory name, and nothing else: other files can be left in a testing
directory (a thumbnail written by a concurrent request, a file from a capture
whose row was never committed, a project's `packages/`), and they are left
with their directory, which is logged (`testing_purge_file_left`). Nothing is
found by listing a directory. A stored image path is written by the server
from the row's own volume or project directory, never from a client
(tests/unit/test_testing_space_access.py,
test_stored_image_paths_are_written_by_the_server_only). The testing
account's own record and image deletes unlink only what passes the same
check (testing_unlinks). Before each unlink the path must
lie inside `<known root>/<testing directory>/` with no symlink below the
root, and a symlink as the file itself is not unlinked through
(_testing_place, _unlink_named); directories go with os.rmdir only, when
empty.

Accepted limit, the clock: expiry trusts the unit's clock. A unit without
network time restores its last saved time at start, so its clock is behind,
and both the dates written and the comparison use that same clock. A clock
set far ahead by hand would make every testing volume due.

Vers

The testing space is split by concern. This module holds the codes and
messages, the namespace, the space's settings and its account, who reaches
which space, the date a purge writes on a volume it is removing
(REMOVING_AT), and the shift of every testing volume's date by a new term
(_shift_expiry). The rest is in sibling modules:

  testing_space_expiry  the dates, the refusals while a volume is removed,
                        and the row locks a purge takes
  testing_space_files   removing the files the testing rows name, and the rows
  testing_space_purge   the purge, clear, and the hourly scheduler
                        (testing_expiry_scheduler)

Every part logs under the name app.core.testing_space.

Its tests are in backend/tests/unit (test_testing_space_*.py); run them
with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

from datetime import datetime as _datetime, timedelta as _timedelta
from typing import Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.kept_volumes import KeepRefused
from app.core.project_names import TESTING_PREFIX, TESTING_PROJECT_PREFIX
from app.models.user import User as _User

TESTING_ROLE = "testing"

# Problem codes.
CROSS_SPACE = "cross_space"
TESTING_VOLUME = "testing_volume"
TESTING_ACCOUNT = "testing_account"
NAME_RESERVED = "name_reserved"
TESTING_NAME_REQUIRED = "testing_name_required"
TESTING_VOLUME_CODES = "testing_volume_codes"
ACCOUNT_REQUIRED = "account_required"
SPACE_OFF = "space_off"
USERNAME_TAKEN = "username_taken"
NO_TESTING_ACCOUNT = "no_testing_account"
ACCOUNT_EXISTS = "account_exists"
PASSWORD_EMPTY = "password_empty"
PASSWORD_INVALID = "password_invalid"
TESTING_RESERVE = "testing_reserve"

# The bounds PUT /system/testing accepts for testing_expiry_days.
MIN_EXPIRY_DAYS = 1
MAX_EXPIRY_DAYS = 365
# The bounds PUT /system/testing accepts for testing_reserve_gb, and the bytes in one of its GB.
MIN_RESERVE_GB = 1
MAX_RESERVE_GB = 10000
BYTES_PER_GB = 10 ** 9
# The longest username the testing account may have: 150, or users.username's length if shorter.
USERNAME_MAX_LENGTH = min(150, _User.__table__.c.username.type.length or 150)

CROSS_SPACE_MESSAGE = (
    "One side of this move is testing work and the other is real work. Testing and real work "
    "are kept apart: nothing moves between them."
)
TESTING_VOLUME_MESSAGE = (
    "This is a testing volume. Captua always keeps testing volumes on the unit and never "
    "releases them into real work."
)
NAME_RESERVED_MESSAGE = (
    f"Names that begin with {TESTING_PREFIX}, in any capitals or accents, are kept for the testing space. "
    "Real work cannot use one."
)
TESTING_NAME_REQUIRED_MESSAGE = (
    f"A testing project's name begins with {TESTING_PROJECT_PREFIX}, and a testing volume's file name stem "
    f"and reference code with {TESTING_PREFIX}."
)
TESTING_VOLUME_CODES_MESSAGE = (
    "The testing account does not set or change a volume's file name stem or reference code."
)
# The message of each namespace code (namespace_problem).
NAMESPACE_MESSAGES = {NAME_RESERVED: NAME_RESERVED_MESSAGE, TESTING_NAME_REQUIRED: TESTING_NAME_REQUIRED_MESSAGE}
TESTING_ACCOUNT_MESSAGE = (
    "This is the unit's testing account. It is managed only through the unit's testing settings."
)

ACCOUNT_REQUIRED_MESSAGE = (
    "The unit has no testing account yet. Give a username and a password to create it with the space."
)
SPACE_OFF_MESSAGE = (
    "The testing space is being switched off. The testing account's username and password are changed "
    "only while it is on, or through the account settings."
)
USERNAME_TAKEN_MESSAGE = "Another user already has this username."
NO_TESTING_ACCOUNT_MESSAGE = "The unit has no testing account. Switch the testing space on to create it."
ACCOUNT_EXISTS_MESSAGE = "Another testing account was created meanwhile. A unit has only one."
PASSWORD_EMPTY_MESSAGE = "The testing account's password cannot be empty."
PASSWORD_INVALID_MESSAGE = "The testing account's password holds characters that cannot be stored."
TESTING_RESERVE_MESSAGE = (
    "The unit's storage is nearly full, and the space left is kept for real work. Testing captures "
    "are refused until an administrator frees space or lowers the reserve."
)

# (project_id, volume_id): where a record sits, or a volume's new place.
Place = Tuple[Optional[int], Optional[int]]


class SpaceRefused(KeepRefused):
    """A write refused because it would join testing and real work: an HTTP status and a {code, message} detail.

    A KeepRefused, so the routes that already answer the kept volumes'
    refusals answer these the same way.
    """


def is_testing(db: Session, *, project_id: Optional[int] = None, volume_id: Optional[int] = None) -> bool:
    """Whether a place is testing work: the volume's flag when there is a volume, else the project's.

    A place with neither, or an id with no row, is real work.
    Read without a lock: `testing` never changes after insert.
    """
    from app.models.volume import Volume
    from app.models.project import Project

    if volume_id is not None:
        return bool(db.query(Volume.testing).filter(Volume.id == volume_id).scalar())
    if project_id is not None:
        return bool(db.query(Project.testing).filter(Project.id == project_id).scalar())
    return False


def refuse_cross_space(db: Session, source: Place, target: Place) -> None:
    """SpaceRefused (409, cross_space) for a move between testing and real work, in either direction.

    `source` and `target` are (project_id, volume_id): where a record
    is and where it goes, or a volume itself (None, its id) and its new
    parent (None, parent id) or new project (project id, None). Called
    before the kept-volume checks, so a move out of a testing volume is
    named for what it is.
    """
    if is_testing(db, project_id=source[0], volume_id=source[1]) != is_testing(
            db, project_id=target[0], volume_id=target[1]):
        raise SpaceRefused(409, CROSS_SPACE, CROSS_SPACE_MESSAGE)


def refuse_testing_volume(volume) -> None:
    """SpaceRefused (409, testing_volume) when `volume` is a testing volume."""
    if volume is not None and volume.testing:
        raise SpaceRefused(409, TESTING_VOLUME, TESTING_VOLUME_MESSAGE)


def namespace_problem(testing: bool, value, project: bool = False) -> Optional[str]:
    """The code refusing `value` as a name, stem or reference code of work in this space, or None.

    For testing work (`testing`), a value that does not begin with
    TESTING_PREFIX, or for a project's name (`project`) with
    TESTING_PROJECT_PREFIX, is `testing_name_required`; for real work, a
    value in the reserved namespace (project_names.in_reserved_namespace,
    which reads the directory name too, and covers both prefixes) is
    `name_reserved`. None passes.
    """
    from app.core.project_names import in_reserved_namespace

    if value is None:
        return None
    if testing:
        prefix = TESTING_PROJECT_PREFIX if project else TESTING_PREFIX
        return None if isinstance(value, str) and value.startswith(prefix) else TESTING_NAME_REQUIRED
    return NAME_RESERVED if in_reserved_namespace(value) else None


def refuse_namespace(testing: bool, *values, project: bool = False) -> None:
    """SpaceRefused (409, name_reserved or testing_name_required) for the first of `values` namespace_problem refuses."""
    for value in values:
        code = namespace_problem(testing, value, project=project)
        if code is not None:
            raise SpaceRefused(409, code, NAMESPACE_MESSAGES[code])


def display_name_max_length() -> int:
    """The longest display name a testing project takes: projects.name's length less the project prefix's."""
    from app.models.project import Project

    return Project.__table__.c.name.type.length - len(TESTING_PROJECT_PREFIX)


def stored_project_name(testing: bool, name):
    """The name a project of this space is stored under, for the name a caller sends.

    A testing project's is the name with TESTING_PROJECT_PREFIX before it,
    whatever the name holds; a real project's is the name as sent. The
    inverse of project_names.display_project_name.
    """
    if testing and isinstance(name, str):
        return TESTING_PROJECT_PREFIX + name
    return name


def series_stem(volume_id: int) -> str:
    """A testing volume's file name stem: TESTING_PREFIX and the volume's id, zero-padded to six digits.

    Wider when the id has more digits. Given by POST /volumes/ in the
    transaction that inserts the volume, so every testing volume has its
    stem before anything can capture into it; the model's guards keep it
    from changing once the volume has captured. With the prefix's 15
    characters, ids of up to 12 digits fit FILENAME_STEM_MAX_LENGTH (27),
    and the stem matches FILENAME_STEM_PATTERN. It never begins with
    TESTING_PROJECT_PREFIX, so no testing project's directory is a stem
    (app.core.project_names, TESTING_PROJECT_PREFIX). A testing volume has no
    reference code: external_id stays null, which the model allows beside
    a stem.
    """
    return f"{TESTING_PREFIX}{int(volume_id):06d}"


def refuse_testing_volume_codes(*values) -> None:
    """SpaceRefused (409, testing_volume_codes) when any of `values` (a stem, a reference code) is set."""
    if any(value is not None for value in values):
        raise SpaceRefused(409, TESTING_VOLUME_CODES, TESTING_VOLUME_CODES_MESSAGE)


def refuse_testing_account(user, status: int = 409) -> None:
    """SpaceRefused (`status`, testing_account) when `user` is the testing account.

    For the ordinary user routes: the role change, activation, deletion
    (409, an admin acting on the account) and the password reset (403, the
    account acting on itself).
    """
    if user is not None and user.role == TESTING_ROLE:
        raise SpaceRefused(status, TESTING_ACCOUNT, TESTING_ACCOUNT_MESSAGE)


# ---------------------------------------------------------------------------
# The space's settings and its account (GET/PUT /system/testing, PATCH /system/testing/account)
# ---------------------------------------------------------------------------

def testing_account(db: Session):
    """The unit's testing account, the one user with the testing role, or None."""
    from app.models.user import User

    return db.query(User).filter(User.role == TESTING_ROLE).first()


def free_bytes() -> Optional[int]:
    """Free bytes on the file system that holds the active projects root, or None when they cannot be read.

    Read as GET /system/storage reads them (storage_override.projects_root_usage).
    """
    from app.core.storage_override import projects_root_usage

    usage, _problem = projects_root_usage()
    return None if usage is None else usage.free


def free_gb(free: Optional[int] = None, *, read: bool = True) -> Optional[float]:
    """Free space in GB of 10^9 bytes, rounded down to one decimal; None when it cannot be read.

    Rounded down, so the figure shown never claims more than there is; the
    reserve is compared in bytes (refuse_below_reserve). `free` is used
    when given; otherwise, with `read`, it is read now (free_bytes).
    """
    if free is None and read:
        free = free_bytes()
    return None if free is None else (free // (BYTES_PER_GB // 10)) / 10


def refuse_below_reserve(db: Session) -> None:
    """HTTPException 507 `testing_reserve` when free space on the active projects root is below the reserve.

    Free space that cannot be read is refused the same way. The detail
    carries `free_gb` (null when unreadable) and `reserve_gb`; the message
    names no figure. The routes that write files for testing material call
    it for the testing account before any camera is touched, any number
    taken or any file written: POST /cameras/capture and /cameras/capture/dual,
    POST /records/{id}/images and POST /volumes/. Real work is never
    passed to it. The thumbnail GET is not checked: it rewrites a small file
    derived from an image already stored.

    The reserve is the larger of the testing reserve and the storage reserve
    (settings.STORAGE_RESERVE_GB, app.core.storage_override), so the testing
    account never writes into space real work is refused; the code stays
    `testing_reserve` and `reserve_gb` is that larger figure.
    """
    from fastapi import HTTPException
    from app.core import unit_mode
    from app.core.config import settings

    reserve_gb = max(unit_mode.testing_settings(db).reserve_gb, max(0, int(settings.STORAGE_RESERVE_GB)))
    free = free_bytes()
    if free is not None and free >= reserve_gb * BYTES_PER_GB:
        return
    raise HTTPException(status_code=507, detail={
        "code": TESTING_RESERVE, "message": TESTING_RESERVE_MESSAGE,
        "free_gb": free_gb(free, read=False), "reserve_gb": reserve_gb,
    })


def as_api(db: Session) -> dict:
    """The GET /system/testing body. Never carries the password or its hash."""
    from app.core import unit_mode
    from app.models.volume import Volume
    from app.models.project import Project

    settings = unit_mode.testing_settings(db)
    account = testing_account(db)
    return {
        "enabled": settings.enabled,
        "username": account.username if account is not None else None,
        "account_active": bool(account.is_active) if account is not None else False,
        "expiry_days": settings.expiry_days,
        "reserve_gb": settings.reserve_gb,
        "free_gb": free_gb(),
        "projects": db.query(Project).filter(Project.testing.is_(True)).count(),
        "volumes": db.query(Volume).filter(Volume.testing.is_(True)).count(),
    }


def _log(db: Session, category: str, action: str, actor: str, subject: Optional[str], detail: str,
         level: str = "INFO") -> None:
    """A system_logs row added to `db`, committed with the change it records."""
    from app.models.system_log import SystemLog

    db.add(SystemLog(level=level, category=category, action=action, actor=actor[:150] if actor else None,
                     subject=subject[:300] if subject else None, detail=detail[:500]))


def _hashed(password: Optional[str]) -> Optional[str]:
    """The password's hash by app.core.security.hash_password, as POST /auth/register stores it; None for None.

    SpaceRefused (422, password_empty) for an empty password, and (422,
    password_invalid) for one that cannot be encoded as UTF-8, such as a
    lone surrogate; neither message carries the value. Called before
    the settings row is locked, since hashing takes long on the unit and the
    lock holds back the creation of volumes.
    """
    from app.core.security import hash_password

    if password is None:
        return None
    if password == "":
        raise SpaceRefused(422, PASSWORD_EMPTY, PASSWORD_EMPTY_MESSAGE)
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        raise SpaceRefused(422, PASSWORD_INVALID, PASSWORD_INVALID_MESSAGE) from None
    return hash_password(password)


def _change_account(db: Session, account, *, username: Optional[str], hashed_password: Optional[str],
                    active: Optional[bool]) -> list:
    """_write_account's change of an existing account; the changes to log.

    A new password, and a change from active to inactive, end the account's
    sessions (app.api.auth.end_sessions), and its token_version is read again.
    """
    changes = []
    ends_sessions = False
    if username is not None and username != account.username:
        changes.append(f"username {account.username} -> {username}")
        account.username = username
    if hashed_password is not None:
        changes.append("password")
        account.hashed_password = hashed_password
        ends_sessions = True
    if active is not None:
        if account.is_active and not active:
            ends_sessions = True
        account.is_active = bool(active)
    if ends_sessions:
        from app.api.auth import end_sessions
        end_sessions(db, account.id)
        db.expire(account, ["token_version"])
    return changes


def _write_account(db: Session, account, *, actor: str, username: Optional[str] = None,
                   hashed_password: Optional[str] = None, active: Optional[bool] = None):
    """Create the testing account (when `account` is None) or change it; flushed, not committed.

    The one writer of the account's row. A new account needs `username`
    and `hashed_password` (_hashed), and is active. A new password, and a
    change from active to inactive, each raise the account's token_version
    by one, so every token issued before is refused (app.api.auth); the raise
    is one UPDATE that adds one to the stored value (app.api.auth.end_sessions),
    in the transaction of the password or the flag, and the account's
    token_version is read again afterwards, so no flush writes an older
    value back and raises made at the same time all count; a new
    username and a return to active leave it. A username another user
    holds is SpaceRefused (409, username_taken); a second testing account
    that committed after `account` was read is refused by
    uq_users_one_testing_account and answered SpaceRefused (409,
    account_exists) after a rollback. Logs `testing_account_created`, or
    `testing_account_changed` for a new username or password, the password
    named only as "password"; making the account active or inactive is
    logged with the space's change by the caller.
    """
    from app.models.user import User

    if username is not None:
        holder = db.query(User).filter(User.username == username).first()
        if holder is not None and (account is None or holder.id != account.id):
            db.rollback()
            raise SpaceRefused(409, USERNAME_TAKEN, USERNAME_TAKEN_MESSAGE)
    created = account is None
    changes = []
    if created:
        account = User(username=username, hashed_password=hashed_password,
                       role=TESTING_ROLE, is_active=True, token_version=0)
        db.add(account)
    else:
        changes = _change_account(db, account, username=username, hashed_password=hashed_password, active=active)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if username is not None and db.query(User).filter(User.username == username).first() is not None:
            raise SpaceRefused(409, USERNAME_TAKEN, USERNAME_TAKEN_MESSAGE)
        raise SpaceRefused(409, ACCOUNT_EXISTS, ACCOUNT_EXISTS_MESSAGE)
    if created:
        _log(db, "access", "testing_account_created", actor, account.username, "role testing, active")
    elif changes:
        _log(db, "access", "testing_account_changed", actor, account.username, "; ".join(changes))
    return account


def change(db: Session, *, actor: str, enabled: bool, username: Optional[str] = None,
           password: Optional[str] = None, expiry_days: Optional[int] = None,
           reserve_gb: Optional[int] = None) -> None:
    """Apply PUT /system/testing; commits, or raises SpaceRefused with nothing changed.

    Switching on creates the account when there is none (`username` and
    `password` both needed, else 422 account_required), or makes the
    existing one active and applies the `username` and `password` sent;
    a new password ends the account's sessions. Switching off makes the
    account inactive and ends its sessions, which stay ended when the
    space is switched on again, and leaves the testing material as it is;
    credentials sent with it are 422 space_off. An empty password is 422
    password_empty. A new `expiry_days` is stored and committed with the
    rest; then every testing volume's testing_expires_at no transaction
    holds is shifted by the difference, in a statement of its own that
    waits for no lock (_shift_expiry says what holds for the dates). `reserve_gb` is stored as given. The
    password is hashed first, then the settings row is locked
    (unit_mode.lock_testing_settings). Logs `testing_space_changed` when
    `enabled`, `expiry_days` or `reserve_gb` changes.
    """
    from app.core import unit_mode

    if not enabled and (username is not None or password is not None):
        raise SpaceRefused(422, SPACE_OFF, SPACE_OFF_MESSAGE)
    hashed_password = _hashed(password)
    before = unit_mode.lock_testing_settings(db)
    account = testing_account(db)
    if enabled and account is None and (username is None or hashed_password is None):
        db.rollback()
        raise SpaceRefused(422, ACCOUNT_REQUIRED, ACCOUNT_REQUIRED_MESSAGE)
    if enabled:
        account = _write_account(db, account, actor=actor, username=username,
                                 hashed_password=hashed_password, active=True)
    elif account is not None:
        account = _write_account(db, account, actor=actor, active=False)
    expiry = before.expiry_days if expiry_days is None else expiry_days
    reserve = before.reserve_gb if reserve_gb is None else reserve_gb
    unit_mode.store_testing_settings(db, actor=actor, enabled=enabled,
                                     user_id=account.id if account is not None else before.user_id,
                                     expiry_days=expiry, reserve_gb=reserve)
    changes = []
    if before.enabled != bool(enabled):
        changes.append(f"enabled {before.enabled} -> {bool(enabled)}")
    if before.expiry_days != expiry:
        changes.append(f"expiry_days {before.expiry_days} -> {expiry}")
    if before.reserve_gb != reserve:
        changes.append(f"reserve_gb {before.reserve_gb} -> {reserve}")
    if changes:
        _log(db, "system", "testing_space_changed", actor, None, "; ".join(changes))
    db.commit()
    # After the commit, so the settings row is never held while volumes are
    # waited for: the shift waits for no lock (_shift_expiry).
    if expiry != before.expiry_days:
        _shift_expiry(db, expiry - before.expiry_days)
        db.commit()


def change_account(db: Session, *, actor: str, username: Optional[str] = None,
                   password: Optional[str] = None) -> None:
    """Apply PATCH /system/testing/account: a new username, a new password, or both; commits.

    SpaceRefused (404, no_testing_account) when the unit has none, and
    (422, password_empty) for an empty password. A new password ends the
    account's sessions: every token issued before is refused. A new
    username leaves them. The account's active flag and the space's
    settings are left as they are. The password is hashed first, then the
    settings row is locked.
    """
    from app.core import unit_mode

    hashed_password = _hashed(password)
    unit_mode.lock_testing_settings(db)
    account = testing_account(db)
    if account is None:
        db.rollback()
        raise SpaceRefused(404, NO_TESTING_ACCOUNT, NO_TESTING_ACCOUNT_MESSAGE)
    _write_account(db, account, actor=actor, username=username, hashed_password=hashed_password)
    db.commit()


# ---------------------------------------------------------------------------
# Who reaches which space (app.core.space_routes, app.api.space.enforce_space)
# ---------------------------------------------------------------------------

NOT_FOUND = "not_found"
NOT_FOUND_MESSAGE = "Not found."
SPACE_ADMIN_ONLY = "space_admin_only"
SPACE_ADMIN_ONLY_MESSAGE = "Only an administrator lists the testing space's material."

# The value of the `space` query parameter on the list and count routes.
TESTING_SPACE = "testing"


def not_found_detail() -> dict:
    """The detail of the 404 that answers material in a space the caller does not reach."""
    return {"code": NOT_FOUND, "message": NOT_FOUND_MESSAGE}


def _project_space(db: Session, project_id) -> Optional[bool]:
    from app.models.project import Project

    row = db.query(Project.testing).filter(Project.id == project_id).first()
    return None if row is None else bool(row.testing)


def _project_name_space(db: Session, name, testing_caller: bool = False) -> Optional[bool]:
    """The space of the project a caller names by name.

    The testing account sends a display name, which names the testing
    project stored under stored_project_name(True, name): testing, or None
    when there is none; it never names a real project. Anyone else sends
    the name as stored, compared exactly as the capture routes compare it:
    a real project's name, or None. A name only a testing project is
    stored under (one that begins with the prefix) names testing work, so
    it is refused like any other testing target rather than left to a
    handler that would find the testing project by it.
    """
    from app.models.project import Project

    if testing_caller:
        row = (db.query(Project.testing)
               .filter(Project.name == stored_project_name(True, name), Project.testing.is_(True)).first())
    else:
        row = db.query(Project.testing).filter(Project.name == name).first()
    return None if row is None else bool(row.testing)


def _volume_space(db: Session, volume_id) -> Optional[bool]:
    from app.models.volume import Volume

    row = db.query(Volume.testing).filter(Volume.id == volume_id).first()
    return None if row is None else bool(row.testing)


def _record_space(db: Session, record_id) -> Optional[bool]:
    """A record's space: its volume's when it is in one, else its project's, else real work."""
    from app.models.record import Record

    row = db.query(Record.project_id, Record.volume_id).filter(Record.id == record_id).first()
    if row is None:
        return None
    return is_testing(db, project_id=row.project_id, volume_id=row.volume_id)


def _image_space(db: Session, image_id) -> Optional[bool]:
    from app.models.record import RecordImage

    row = db.query(RecordImage.record_id).filter(RecordImage.id == image_id).first()
    return None if row is None else _record_space(db, row.record_id)


def _annotation_space(db: Session, annotation_id) -> Optional[bool]:
    from app.models.record import RecordAnnotation

    row = db.query(RecordAnnotation.record_id).filter(RecordAnnotation.id == annotation_id).first()
    return None if row is None else _record_space(db, row.record_id)


def _camera_settings_space(db: Session, settings_id) -> Optional[bool]:
    from app.models.camera import CameraSettings

    row = db.query(CameraSettings.record_image_id).filter(CameraSettings.id == settings_id).first()
    return None if row is None else _image_space(db, row.record_image_id)


def manifest_space(manifest, projects_dir) -> bool:
    """Whether a capture manifest is the testing space's: read from its directory's name alone.

    The directory is the first part, under the projects root, of the
    directory the manifest's paths are relative to
    (app.core.integrity.manifest_base): a project's directory, a stemmed
    volume's `<stem>/`, or, for a retired manifest under
    `.retired-manifests/`, the `<dir>` its file name carries. It is the
    testing space's when its name begins with the prefix
    (project_names.is_testing_directory): a testing project's directory
    and a testing volume's stem do, and no real one does. Every other
    manifest is real work's, one in a directory no row names included.
    """
    from pathlib import Path

    from app.core.integrity import manifest_base
    from app.core.project_names import is_testing_directory

    root = Path(projects_dir)
    base = manifest_base(Path(manifest), root)
    try:
        parts = base.relative_to(root).parts
    except ValueError:
        return False
    return bool(parts) and is_testing_directory(parts[0])


def manifest_filter(db, testing: bool, projects_dir):
    """include(manifest) for the manifests read on behalf of work in one space: those of that space only.

    A manifest's space is manifest_space, read from its directory's name;
    nothing is read from the database, and `db` is not used. Used by the
    export's bag manifest and by every fixity check made for one volume or
    one space (app.core.integrity.build_fixity_index).
    """
    want = bool(testing)

    def include(manifest) -> bool:
        return manifest_space(manifest, projects_dir) is want

    return include


def manifest_filter_for_images(images, projects_dir):
    """manifest_filter for the space of `images` (one volume's or one move's), or None when there are none.

    The images' space is read from the database (their record's volume or
    project); the manifests' from their directories' names.
    """
    from sqlalchemy.orm import object_session

    images = [img for img in images if img is not None]
    if not images:
        return None
    db = object_session(images[0])
    if db is None:
        return None
    return manifest_filter(db, bool(_record_space(db, images[0].record_id)), projects_dir)


def _capture_spaces(db: Session, capture_id) -> frozenset:
    """The spaces of the images that carry a capture id, from the database only.

    No manifest is read on a request: a testing capture line that no image
    carries is kept out of real work by the export's and the fixity
    checks' manifest filter (manifest_filter).
    """
    from app.models.record import RecordImage

    spaces = set()
    for (record_id,) in db.query(RecordImage.record_id).filter(RecordImage.capture_id == capture_id).all():
        space = _record_space(db, record_id)
        if space is not None:
            spaces.add(space)
    return frozenset(spaces)


_RESOLVERS = {
    "project": _project_space,
    "project_name": _project_name_space,
    "volume": _volume_space,
    "record": _record_space,
    "image": _image_space,
    "annotation": _annotation_space,
    "camera_settings": _camera_settings_space,
}


def space_of(db: Session, kind: str, value, testing_caller: bool = False) -> Optional[bool]:
    """Whether the material a target names is testing work (True) or real work (False); None when there is no such row.

    One resolver per kind: a project and a volume by their own flag, a
    project named by its exact name as the capture routes find it, a
    record by is_testing over its volume or project, an image and an
    annotation by their record, a camera settings row by its image. A
    record list is resolved one record at a time by the caller. Read
    without a lock: `testing` never changes after insert, and a record or
    image that moves keeps its space (refuse_cross_space). A project name
    is read in the namespace of the caller (`testing_caller` for the
    testing account; _project_name_space).
    """
    if kind == "project_name":
        return _project_name_space(db, value, testing_caller)
    return _RESOLVERS[kind](db, value)


def spaces_of(db: Session, kind: str, value, testing_caller: bool = False) -> frozenset:
    """The spaces of the material a target names: empty when it names nothing.

    One space for every kind space_of resolves; a capture id (kind
    `capture`) is in the space of every image that carries it, so it can be
    in both.
    """
    if kind == "capture":
        return _capture_spaces(db, value)
    space = space_of(db, kind, value, testing_caller)
    return frozenset() if space is None else frozenset({space})


def _record_testing(record):
    """SQL truth of "this record is testing work", for `record` (the model or an alias); never NULL."""
    from sqlalchemy import and_, exists, or_
    from sqlalchemy.orm import aliased
    from app.models.volume import Volume
    from app.models.project import Project

    # Aliases, so a query that already joins volumes or projects is not
    # correlated with them.
    volume = aliased(Volume)
    project = aliased(Project)
    return or_(
        and_(record.volume_id.isnot(None),
             exists().where(volume.id == record.volume_id, volume.testing.is_(True))),
        and_(record.volume_id.is_(None),
             exists().where(project.id == record.project_id, project.testing.is_(True))),
    )


def _image_testing(image):
    from sqlalchemy import exists
    from sqlalchemy.orm import aliased
    from app.models.record import Record

    record = aliased(Record)
    return exists().where(record.id == image.record_id, _record_testing(record))


def testing_clause(model):
    """SQL truth of "this row is testing work" for a row of `model`, as space_of decides it; never NULL.

    `model` is Project, Volume, Record, RecordImage, CameraSettings or
    RecordStatusChange. A status change belongs to its record's space
    while the record exists, and to the space of the volume stored on it
    once the record is deleted.
    """
    from sqlalchemy import and_, exists, or_
    from sqlalchemy.orm import aliased
    from app.models.camera import CameraSettings
    from app.models.volume import Volume
    from app.models.project import Project
    from app.models.record import Record, RecordImage, RecordStatusChange

    if model is Project or model is Volume:
        return model.testing.is_(True)
    if model is Record:
        return _record_testing(Record)
    if model is RecordImage:
        return _image_testing(RecordImage)
    if model is CameraSettings:
        image = aliased(RecordImage)
        return exists().where(image.id == CameraSettings.record_image_id, _image_testing(image))
    if model is RecordStatusChange:
        record = aliased(Record)
        volume = aliased(Volume)
        return or_(
            and_(RecordStatusChange.record_id.isnot(None),
                 exists().where(record.id == RecordStatusChange.record_id, _record_testing(record))),
            and_(RecordStatusChange.record_id.is_(None),
                 exists().where(volume.id == RecordStatusChange.volume_id, volume.testing.is_(True))),
        )
    raise ValueError(f"no testing clause for {model!r}")


def lists_testing(user, space: Optional[str]) -> bool:
    """Whether a list or count route lists testing rows for `user`, who asked for `space`.

    The testing account lists testing rows only; an operator and a reviewer
    real rows only; an administrator real rows, or testing rows when it
    asks with `space=testing`. `space=testing` from anyone but an
    administrator is a 403 (`space_admin_only`).
    """
    from fastapi import HTTPException

    if space == TESTING_SPACE and user.role != "admin":
        raise HTTPException(status_code=403, detail={"code": SPACE_ADMIN_ONLY, "message": SPACE_ADMIN_ONLY_MESSAGE})
    return user.role == TESTING_ROLE or space == TESTING_SPACE


def scope_query(query, model, user, space: Optional[str]):
    """`query` filtered to the rows of `model` in the space `user` lists (lists_testing).

    Used by every list and count route over projects, volumes, records,
    images, camera settings rows and status changes; the filter is a
    correlated EXISTS on `model`, so `model` must be in the query's FROM.
    """
    from sqlalchemy import not_

    clause = testing_clause(model)
    return query.filter(clause if lists_testing(user, space) else not_(clause))


def space_query_param():
    """The `space` query parameter of a list or count route: absent, or `testing`."""
    from fastapi import Query

    return Query(None, pattern=f"^{TESTING_SPACE}$",
                 description="`testing` lists the testing space's material; an administrator only.")


# ---------------------------------------------------------------------------
# The date a purge writes, the codes the purge shares with the routes, and a new term's shift
# ---------------------------------------------------------------------------

# The testing_expires_at a purge writes on every volume it is removing, committed before any file
# goes: a volume carrying it takes no capture or upload (refuse_volume_being_removed), no refresh or
# new term moves it, and the next run or clear completes its removal (purge_volume).
REMOVING_AT = _datetime(1970, 1, 1)

TESTING_VOLUME_BUSY = "testing_volume_busy"
TESTING_VOLUME_BUSY_MESSAGE = "A capture is writing to this volume. Try again once it has finished."
TESTING_VOLUME_COPYING_MESSAGE = "This volume is being copied to a USB drive. Try again once the copy has finished."
TESTING_RECORD_NEEDS_VOLUME = "testing_record_needs_volume"
TESTING_RECORD_NEEDS_VOLUME_MESSAGE = "A testing record always belongs to a testing volume."


def _shift_statement(days: int, dialect: str):
    """The UPDATE moving every testing volume's date by `days`, on the volumes it can lock at once.

    The rows are chosen by a subquery FOR UPDATE SKIP LOCKED on PostgreSQL
    (SQLite takes no row locks), so the statement never waits: a volume a
    capture or a purge holds is left as it is. A volume a purge has marked
    (REMOVING_AT) is never moved.
    """
    from sqlalchemy import func, select, update
    from app.models.volume import Volume

    column = Volume.testing_expires_at
    chosen = (select(Volume.id)
              .where(Volume.testing.is_(True), column.isnot(None), column != REMOVING_AT)
              .with_for_update(skip_locked=True))
    shifted = func.datetime(column, f"{days:+d} days") if dialect == "sqlite" else column + _timedelta(days=days)
    return (update(Volume)
            .where(Volume.id.in_(chosen), column.isnot(None), column != REMOVING_AT)
            .values(testing_expires_at=shifted)
            .execution_options(synchronize_session=False))


def _shift_expiry(db: Session, days: int) -> None:
    """Every testing volume's date moved by `days`, in a transaction of its own that holds no settings row.

    Called by change() after the new term is committed. What holds for the
    dates after a term change: every testing volume that no transaction
    held when the statement ran is moved by the difference, so it is its
    last capture plus the new term. A volume a purge held is going. A
    volume a capture held keeps the date that capture writes: the
    capture's refresh (refresh_expiry) reads the term when it runs, without
    a lock, so a refresh that ran after the term's commit wrote last
    capture plus the new term, and one that ran before it wrote last
    capture plus the old term, which stays until the volume's next capture.
    A capture whose refresh read the new term and that committed in the
    moment between the term's commit and this statement is moved once more,
    by the difference again; that window is one request's two statements.
    """
    if not days:
        return
    db.execute(_shift_statement(days, db.get_bind().dialect.name))
